-- 037: every Message Batch a poll or a re-read submits, written down the moment Anthropic
-- accepts it, so a run killed while it waits does not lose what it paid for (HIR-577).
--
-- Before this, the batch ID lived only in the waiting process. A killed run (a shell's time
-- limit, a restart, a closed laptop) left a finished batch at Anthropic for 29 days with
-- nobody to collect it, and the next run submitted the same jobs again. Now the next run
-- collects it first (app/pipeline.py, `resume_open_batches`) and leaves its jobs out of any
-- new batch while it is still processing.
--
-- applied_at NULL = still to collect. outcome says how the row was closed:
--   applied        its results went through the same storage as a fresh batch
--   gone           Anthropic no longer knows the batch (404); its jobs went back in the queue
--   stale_version  read with an older extractor version; not stored, the jobs are read again
--
-- To undo: a migration that drops the table; only app/pipeline.py and `python -m app
-- batches` use it.

CREATE TABLE extraction_batch (
    batch_id     TEXT PRIMARY KEY,           -- Anthropic's id, msgbatch_...
    submitted_at TEXT NOT NULL,              -- ISO timestamp, UTC
    version      TEXT NOT NULL,              -- extractor_version the requests were built with
    job_ids_json TEXT NOT NULL,              -- JSON list of the job ids in the batch
    applied_at   TEXT,                       -- when the row was closed; NULL while open
    outcome      TEXT                        -- applied | gone | stale_version
);
