## 2026-12-02 — The rules gate watches only what decides who merges (HIR-578)

Chandler, 2026-12-02: "way less, it's only a hindrance at this point."

Since 4 Nov (HIR-142) and 26 Nov (HIR-332) the gate stopped every pull request that touched
an agent's instructions, a skill, AGENTS.md, the PR template, any workflow, or removed a
test. Agents change those files in most process work, so most process pull requests waited
on Chandler's merge, and on a separate reviewer writing the "Did you authorize these?"
list first.

**Decision.** The gate keeps the one thing it exists for: an agent must not be able to
change, unseen, whether a pull request can reach main without Chandler. It watches:

- the gate itself (`scripts/rules_gate.py`, `rules-gate.yml`);
- the merger (`scripts/merge_reviewed.py`, `merge-reviewed.yml`);
- the reviewer's instructions (`.claude/agents/reviewer.md`) and the session settings
  (`.claude/settings.json`: permissions and safety hooks);
- AGENTS.md line by line: only a changed line inside the list of what needs Chandler ("What
  Chandler is asked", up to its "Stops that are not questions" paragraph) or inside "The
  rules gate". The check maps each changed line onto the base branch's copy of AGENTS.md.

Everything else, including a removed or skipped test, is the reviewer's to judge like any
code.

**What this gives up.** A change to a skill, the work-issue steps, the lead agent's routine
or another workflow now merges after agent review only, and Chandler reads about it on
Monday. A removed test is caught only by the reviewer, not by CI.

**How to undo.** Put the paths back in `RULE_FILES` (or a prefix list) in
`scripts/rules_gate.py`, and the removed-test detection back from git history.
