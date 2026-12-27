-- 066: record which reader submitted each Message Batch so the summary-and-facts reader
-- shares extraction_batch with the skills reader (HIR-617).
--
-- Existing rows all came from the skills reader (app/pipeline.py), so they default to
-- 'skills'. The summary-and-facts reader (app/job_facts.py) writes 'facts'.
--
-- To undo: ignore the column (SQLite prior to DROP COLUMN isn't needed for a defaulted
-- text column; only app/pipeline.py and app/job_facts.py read/write it).

ALTER TABLE extraction_batch ADD COLUMN kind TEXT NOT NULL DEFAULT 'skills';
