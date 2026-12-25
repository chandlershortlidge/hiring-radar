-- 064: record the sha256 of the extraction_input sent for each job in a batch (HIR-897).
--
-- When a job's short summary is replaced by its full posting while a batch is in flight
-- (either from an earlier run, during the current run, or between queueing and on_submit),
-- applying the stale batch result would overwrite the full posting's skills, stamp
-- extracted_version/read_version, log a reading against the wrong text, or count a blank
-- read against the new text. Storing the input hash per job lets collection skip stale
-- results and leave the job due for reading.
--
-- NULL for rows created before this migration; resume_open_batches handles NULL gracefully.
--
-- To undo: ignore the column (SQLite prior to DROP COLUMN isn't needed for a nullable text
-- column; only app/pipeline.py reads/writes it).

ALTER TABLE extraction_batch ADD COLUMN input_hashes_json TEXT;
