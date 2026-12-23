-- 062: mark jobs whose raw title named a freelance contract (HIR-1079).
--
-- `clean_title` removes trailing "Freelance" tags ("AI Engineer (Freelance)", "AI Engineer -
-- Freelance - Freelance") so the displayed title stays clean. Recording `freelance` on `job`
-- lets dedup (`app/dedup.py`), duplicate repair (`app/repair.py`), and `duplicate_postings`
-- (`app/invariants.py`) keep a freelance role and a permanent role at the same employer as
-- two separate jobs when their texts differ, instead of merging them on the exact-title path.
--
-- No job data changes. To undo (stop the app first):
--   ALTER TABLE job DROP COLUMN freelance;
--   DELETE FROM schema_migrations WHERE version = 62;

ALTER TABLE job ADD COLUMN freelance INTEGER NOT NULL DEFAULT 0 CHECK (freelance IN (0, 1));
