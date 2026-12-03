## 2026-12-03 — Only two kinds of pull request wait for Chandler's merge: deleting stored jobs, and changing how the score is measured (HIR-610)

**Decided by:** Chandler, 2026-12-02 (HIR-579, step 4 of the order he agreed; the ticket is
his), carried out in HIR-610.

**What was removed.** Since 2026-11-04 (HIR-142) no pull request that touched the agents'
own rules — anything under `.claude/`, `AGENTS.md`, the PR template, the GitHub workflows,
the rules gate's script, the merger's script — merged without him: the "Rules gate" check
stayed red until the reviewer wrote a "Did you authorize these?" list, the PR opened with
three approval lines, and he pressed merge. The merger also refused any PR touching the
labelling guide by path alone. All of that is gone: the check no longer fails for a rule
file, the reviewer no longer labels such a PR `needs-chandler`, the merger no longer stops
on the rule-file list, and no approval lines are asked for a rule change. An eval result
over a stop line no longer reaches him either: the reviewer sends the PR back to its author
with the table.

**What stays.** Two path stops, read from the diff by the merger itself (so a reviewer that
misses one is not the last line), and each labels the PR `needs-chandler` with a comment
naming the reason:

1. deleting stored jobs — a line added anywhere that deletes rows from, drops or empties a
   jobs table (`job`, `job_*`, the postings, the skill mentions), or a table named only at
   run time;
2. changing how the score is measured — the labelling guide and the labeller's
   instructions, the extractor's instructions (its principles, prompt, tool schema and
   model, by the named definitions in `app/extract.py`; the parsers around them are not),
   the eval's rules and stop lines, and the Goldens.

The rules gate's other half stays exactly as it was: a removed or switched-off test still
needs the reviewer's block and still waits for him. His hand-set `needs-chandler` label
still stops any merge. The pause switch (an open **AGENTS PAUSED** ticket) still stops
everything.

**Why.** The stop existed so an agent could not change its own rules unseen. Three things
now do that job without a wait: every commit names its agent (HIR-483), every merge is
tagged, logged with a `rules` fact and undone with one command (HIR-597), and a merge that
touched the rules reaches him the same day on the Risky merges ticket (HIR-608). Being told
the same day, with an undo in hand, costs him less than being asked every time, and the
rule-file stop was holding most process changes for a merge he did not read (HIR-578).

**Two calls made in carrying it out.** The Goldens are a stop even when a ticket asked for
the change, because the merger cannot read tickets and item 4 of his list calls any change
to a Golden irreversible; the reviewer can say in its comment that the ticket asked. And
the extractor's "instructions" are the named top-level definitions (`PRINCIPLES`, `TOOL`,
`DEFAULT_MODEL`, `INPUT_FORMAT`, the three enum tuples the schema is built from,
`taxonomy_block`, `system_prompt`, `extraction_input`, `build_request`); `MAX_TOKENS` and
`extractor_version` are not, and a diff the merger cannot read against that file stops.

**How to undo.** Revert the HIR-610 pull request (`gh workflow run undo-merge.yml -f
pr=N`): the rule-file stop, the approval lines and the red check all come back. To change
only the stop lists, edit `SCORE_PATHS`, `JOB_TABLES` or `GUARDED_EXTRACTOR` in
`scripts/merge_reviewed.py`.
