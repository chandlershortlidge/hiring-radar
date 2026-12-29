## 2026-12-29 — Additive SQLite CHECK-widening column-copy migrations are exempt from the DROP COLUMN hard stop (HIR-1343)

**Ruling (Chandler, 29 Dec 2026, pre-approved Item 7):** CI-verified additive SQLite schema-widening migrations that use the non-destructive column-copy `CHECK`-widening pattern (`ADD COLUMN <tmp> ... CHECK (...)` → unconditional `UPDATE <table> SET <tmp> = <col>` → `DROP COLUMN <col>` → `RENAME COLUMN <tmp> TO <col>`) are exempt from the destructive `DROP COLUMN` hard stop in `scripts/merge_reviewed.py` (and `scripts/paperwork_check.py`, which delegates directly to `merge_reviewed.path_stops`).

**Why:** Pre-approved features such as `HIR-399` (Data Engineer track, `app/migrations/068_data_engineer.sql`), `HIR-1298` (`non-ai-other` family, `app/migrations/065_non_ai_other_family.sql`), and `HIR-241` (`intern` seniority) must widen an enum `CHECK(...)` constraint on `job`. Because SQLite cannot alter a `CHECK` constraint in place, the standard lossless pattern adds a temporary column with the wider `CHECK`, copies every row unconditionally, drops the old column (and its dependent indexes), renames the temporary column back to the exact original column name, and recreates the indexes — losing zero rows and zero columns. Every such migration is already verified by CI round-trip migration tests (`tests/test_allowed_answers.py`, `tests/test_migration_immutability.py`), `PRAGMA integrity_check`, Bug Hunter, and Reviewer; pausing them on `needs-chandler` added manual friction with no safety gain.

**Strict exemption criteria (`_is_additive_check_widening_migration` in `scripts/merge_reviewed.py`):** A `DROP COLUMN` in a newly added `app/migrations/*.sql` file is exempt only when ALL of the following hold within the same single-hunk added migration:

1. No `DROP TABLE`, `DELETE FROM`, or `TRUNCATE` appears anywhere in the migration (on any table).
2. Every `DROP COLUMN` statement parses strictly as `ALTER TABLE <table> DROP COLUMN [IF EXISTS] <col>` and is matched 1-to-1 in strict causal order (`ADD < COPY < DROP < RENAME`) by:
   - `ALTER TABLE <table> ADD COLUMN <tmp_col> ... CHECK (...)` with a well-formed `CHECK` constraint referencing `<tmp_col>`,
   - an unconditional `UPDATE <table> SET <tmp_col> = <col>` (no `WHERE`, `FROM`, conflict clause, or extra assignments), and
   - `ALTER TABLE <table> RENAME COLUMN <tmp_col> TO <col>` restoring the exact same column name `<col>`.
3. **Strict statement allowlist:** Every non-empty statement in the migration must be either part of a 1-to-1 matched widening triad (with zero leftover `ADD`/`UPDATE`/`DROP`/`RENAME` statements) or a `DROP INDEX` / `CREATE [UNIQUE] INDEX` statement; any other statement (stray `RENAME COLUMN`, schema-qualified or whitespace-less `UPDATE`, `CREATE TRIGGER`, `REPLACE INTO`, `ALTER TABLE ... DROP <col>` without `COLUMN`, `ALTER TABLE ... RENAME TO`, etc.), removed/context diff lines, or unclosed SQL comments/quotes fails closed.

**What still hard-pauses (`needs-chandler`):**

- Unapproved spend/billing cap, protection, and deploy-workflow changes (`INFRA_BILLING_PATHS`, plus unapproved `DEPLOY_PATHS`).
- Rulebook, linter, guardrail, and merge-gate self-edits (`GOVERNANCE_PATHS`).
- Unapproved held-out golden and scoring-rule edits (`SCORE_PATHS`).
- Any actual data-deleting SQL (`DROP TABLE`, `DELETE FROM`, `TRUNCATE`, bare `DROP COLUMN`, `DROP COLUMN` paired with a filtered `UPDATE ... WHERE ...`, out-of-order drops, wrong-column renames, or `DROP COLUMN` combined with `DROP TABLE`/`DELETE FROM`).

**Undo:** Revert the PR for HIR-1343 to restore unconditional `'DROP COLUMN' in a migration` stops in `scripts/merge_reviewed.py`.
