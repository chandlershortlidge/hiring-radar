## 2026-12-29 — Answer-checking and tidy-up rules are part of extractor_version (HIR-309)

A change to how the model's answer is checked and tidied in `app/extract.py` or
`app/taxonomy.py` previously left `extractor_version` unchanged. As a result,
`scripts/eval_table.py --version-check` returned `MATCH` (skipping the dev eval), and
already-stored open jobs kept their old stamp and remained on the old parsing rules.

**The rule:**

1. `app/extract.py` defines `RULES_VERSION` (an integer) and folds it into
   `extractor_version` whenever it is non-zero (`f"rules{RULES_VERSION}"`).
2. Bump `RULES_VERSION` by 1 whenever any answer-checking or tidy-up rule changes what is
   stored for the same model answer: `parse_skills`, `_stronger`, `_settle_groups`,
   `parse_seniority`, `parse_german`, `parse_degree`, `parse_production`, `_quoted`, the
   in-text grounding check, `new:` handling, or `Taxonomy.resolve` / `CASE_SENSITIVE` in
   `app/taxonomy.py`.
3. Because `app/targeted_reread.py` derives its `core` hash from `extractor_version` on a
   fixed probe taxonomy, bumping `RULES_VERSION` automatically triggers a full re-read of
   open jobs rather than carrying them over.
4. `app/taxonomy.py` joins `app/extract.py` and `taxonomy/skills.json` as the third eval-gate
   trigger in `scripts/eval_gate.py`, `.github/workflows/eval-run.yml`,
   `scripts/merge_reviewed.py`, and `AGENTS.md`.

**Why `RULES_VERSION` starts at `0`:** `extractor_version` only hashes `RULES_VERSION` when
it is non-zero, so landing this ticket keeps the live stamp byte-identical (`x2-029b652215`)
and triggers zero re-reads today.

**Exception (`app/seniority.py`):** post-read seniority overrides in `app/seniority.py` stay
outside `RULES_VERSION` per Chandler's 4 Dec decision
(`decisions/2026-12-04-hir-537-seniority-rule-after-the-reader.md`). Changes there are
re-applied to stored jobs via the repair workflow (`scripts/reseniority_jobs.py`) without
paying for a model re-read.

**Note for the first future bump:** the first PR that bumps `RULES_VERSION` from `0` to `1`
must also update `trial_version` in `scripts/run_eval.py` to hash `RULES_VERSION` the same
way as `extractor_version`, so prompt-trial stamps stay aligned with live stamps.

Undo: plain `git revert`.
