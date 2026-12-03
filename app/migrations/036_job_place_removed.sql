-- 036: places a repair took off a job on purpose, so a later sighting does not put them back (HIR-589).
--
-- `job_place` only ever gains rows (022): every sighting of a job adds the places it names.
-- A cleanup that deleted a wrong place (the 2 Dec Remote (EU) cleanup, HIR-534) was undone
-- the next morning when the same job was collected again and one of its postings still read
-- as that place. A row here is the correction: ingest never adds that place to that job
-- again, whichever sighting names it.
--
-- reason: one line, what the repair saw ("text: candidates must be based in the UK").
--
-- To undo one correction: delete its row here, and add the place back to `job_place` if the
-- job should count there now. To undo the table: a migration that drops it; only
-- app/ingest.py (reads) and scripts/untag_non_eu_remote.py (writes) use it.

CREATE TABLE job_place_removed (
    job_id     INTEGER NOT NULL REFERENCES job(id) ON DELETE CASCADE,
    place      TEXT NOT NULL,                  -- as job_place.place
    removed_at TEXT NOT NULL,                  -- ISO timestamp, UTC
    reason     TEXT NOT NULL,
    PRIMARY KEY (job_id, place)
) WITHOUT ROWID;
