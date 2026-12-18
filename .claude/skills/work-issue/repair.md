## Repairing a collided pull request

You are here because the lead agent started you with `/work-issue HIR-n repair`
(HIR-305), or because your own pull request came back with a real conflict. GitHub
reports the pull request as conflicted with main (`mergeable_state` `dirty`); nothing
merges it until main is brought into its branch. That is the whole job. It is the one
case where a worker merges main into a branch.

As a repair worker you post no brief, change no label and do not touch the issue's
status: it is In Progress or In Review because its work is done or waiting, and that is
not a second session's claim. You fix nothing the reviewer asked for and add no work of
your own. If the issue has no open pull request, or its pull request no longer collides,
say so and stop.

1. Work on the pull request's existing branch, in its own worktree (step 2, with the
   branch that exists). Never open a second pull request. Name your commits:
   `echo repair/HIR-n > AGENT` in the worktree you commit from — its own, when the branch
   is checked out in an earlier worker's worktree — even if that worktree already has an
   AGENT file (HIR-1077). An `export HR_AGENT=…` alone does not reach the merge commit.
2. `git fetch origin main`, then `git merge origin/main`. If it finishes with no
   conflict, go to 5.
3. `uv run python scripts/collision.py --apply`. It reads git's three versions of every
   collided file and does the one thing that needs no judgment: **where both sides only
   added text at the same place in a prose file (a log, a list in a `.md` file), it
   keeps both** and stages the file. Everything else it lists under `for_senior`, with
   why, and leaves untouched: the same lines changed on both sides, a file one side
   deleted, and any collision in a code or data file, even one where both sides only
   added lines.
4. **A file under `for_senior` you do not resolve by your own reading, however obvious
   it looks.** Hand each to the `senior` agent with the ticket id, the file, what the
   script said, and what each side was doing: the branch's version
   (`git show :2:<path>`), main's (`git show :3:<path>`), their common ancestor
   (`git show :1:<path>`), and which merged pull request changed it on main
   (`git log -3 origin/main -- <path>`).
   - **DECISION** → make exactly that edit, `git add` the file, and add a line to the
     pull request body's "Decisions taken" and "Escalations".
   - **ON CHANDLER'S LIST** → the senior agent cannot settle it without deciding
     something that is his. `git merge --abort`, so the branch is as you found it. Post
     its three lines, unchanged, on the Linear issue under the heading **To approve**,
     with an @mention; label the pull request `needs-chandler`; reply `WAITING` and
     stop.

   **When you cannot start the senior agent** (HIR-401): a worker a lead agent run started
   has no tool for starting agents. Do not settle the file yourself. Run
   `uv run python scripts/collision.py --for-senior` (it writes nothing and prints the
   senior agent's question: why each file was left, main's commits on it, and each
   collision's ancestor, branch and main lines), then `git merge --abort` and push
   nothing. Reply `ASK SENIOR`, then the ticket id on a line of its own, then that
   printed text unchanged. The lead agent asks the senior agent and starts a fresh repair
   worker with its reply.

   **When your prompt carries the senior agent's reply** (the lead agent started you with
   `/work-issue HIR-n repair` and a block headed `Senior agent's reply:`): do steps 2 and
   3 as usual, then treat that reply as the answer step 4 would have got, file by file
   (DECISION → that edit; ON CHANDLER'S LIST → abort and post it, as above). A file under
   `for_senior` that the reply does not cover (main moved on since the question) →
   `git merge --abort` and reply `FAILED`: never ask a second time in the same run.
5. If the branch added an entry to `DECISIONS.md`, leave it where it is: moving it to
   `decisions/` is not a repair.
6. `uv run pytest -q`, and `cd web && npm run build` when `web/` is in the merge. Green →
   commit the merge (`HIR-n: bring main in, repair the collision; <n> tests pass`) and
   push. Red after two tries at the cause → the `senior` agent ("A hard technical
   question", below); still red → `git merge --abort` if nothing is committed, reply
   `FAILED` with the failing test, and stop. Never push a red merge.
7. Comment on the pull request, headed `**Repair: main brought in**`: each file that
   collided and how it was settled (kept both, or the senior agent's decision in one
   sentence). Then reply with one word first, `REPAIRED`, `WAITING` or `FAILED`, and one
   line of what happened (an `ASK SENIOR` reply, step 4, pushes nothing and posts no
   comment). You start no reviewer: whoever started you does. If the pull
   request is your own and you are here from step 5c, carry on there.
