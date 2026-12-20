## 3a. The eval gate (only if the diff touches the extractor or the skill list)

**Check this on every run, before step 4:** `git diff --name-only origin/main...HEAD`. If
it names `app/extract.py` or `taxonomy/skills.json`, AGENTS.md "The eval gate" applies and
the PR cannot merge without a score table. The trigger is that file list, not your
judgment about whether the change could move a score.

**Once, at the end** (HIR-184, AGENTS.md "The eval gate"): do this as the last thing
before the PR, when the build is done and the tests pass. If
`git diff --name-only HEAD...origin/main` names either file, main changed the extractor or
the skill list since your branch was cut: `git merge origin/main` once, now, and test
again, so the run measures your change on top of today's extractor. That is the one
exception to "do not merge main in" (step 5). Once the run is committed, never re-run it
because another extractor or skill-list PR merged afterwards — not to clear a conflict, not
because `--version-check` now says DIFFERENT.

```bash
uv run python scripts/eval_table.py --version-check     # may this PR skip the eval?
```

**MATCH** — the committed baseline already scored this exact extractor, so a run would
re-measure something unchanged. Paste those two version lines into the PR body under a
`## Eval (dev)` heading, say the run was skipped and why, and go to step 4.

**DIFFERENT** — run it:

```bash
uv run python scripts/run_eval.py                       # dev split, 3 repeats, ~60 model calls
uv run python scripts/eval_table.py <run_id>            # the table for the PR body
```

Then, in one commit of its own:

- the whole `evals/results/<run_id>/` directory — **this is not optional.** The run a PR
  commits is the baseline the next extractor change is measured against; not committing it
  is what left skill-list v8 comparable only with v5.
- the table, pasted verbatim into the PR body under `## Eval (dev)`.

`eval_table.py` exits non-zero when a metric fell past a stop line against the baseline
(the two ranking scores' drop never stops it, HIR-184; a skill lost from the top ten in 2
or more readings does, HIR-135). **That is a refusal, not a question**
(HIR-610): commit the result directory anyway so the number is on the record, put the
table in the PR body with the flagged metric, and say in plain words what got worse ("the
model got worse at X by Y against the last measured run"). The PR cannot merge as it is:
the reviewer sends it back with the table, never to Chandler. The fix is yours — a change
that keeps the score, or, if you think the stop line itself is wrong, a ticket for
Chandler, because changing a stop line is one of the two path stops (step 5). Do not
re-run the eval hoping for a kinder number — three repeats is already the average, and
picking the best of several runs is tuning.

The eval finds the API key in the main checkout's `.env` on its own, from any worktree (HIR-299).
**A session with no key at all** (a cloud run) runs nothing here (HIR-696): open the PR, and
the "Eval run" workflow runs the eval on GitHub, commits the result directory to the branch
and writes the `## Eval (dev)` section into the PR body. Wait for it before step 5c; a
drop past a stop line fails that job and is yours to fix, as above.
