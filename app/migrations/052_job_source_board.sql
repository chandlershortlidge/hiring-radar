-- 052: which company board a sighting came from (HIR-858).
--
-- The morning check judges a company board dead when it answers empty after giving us
-- postings. It found those postings by the board's name in the stored link
-- (".../databricks/..."), but many Greenhouse boards link to the company's own careers
-- site instead (Databricks: databricks.com/company/careers/...). For those boards it
-- found no history, so a board that went quiet was never reported.
--
-- `board` is the feeds.json token of the company board a fetch read the posting from,
-- written by ingest from now on (and filled in on the next sighting of a row stored
-- before). NULL for search feeds, feeds without a token, postings added by hand, and
-- rows not seen again since this migration; app/poll.py `board_history` still falls back
-- to the link for those.
--
-- No job data changes. To undo (stop the app first):
--   ALTER TABLE job_source DROP COLUMN board;
--   DELETE FROM schema_migrations WHERE version = 52;

ALTER TABLE job_source ADD COLUMN board TEXT;
