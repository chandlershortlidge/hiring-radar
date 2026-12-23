-- 060: mark job_source rows moved onto a kept job by folding a duplicate copy (HIR-1111).
--
-- When a job board's summary copy is folded into the employer's full posting, the copy's
-- job_source rows move onto the kept job. Dating those moved rows behind the kept job's
-- own link only held until the next search sighting refreshed their last_seen, at which
-- point the Apply button and the daily link check went back to the board's summary page.
--
-- `folded` is 1 for any job_source row moved from a folded copy onto a kept job
-- (`app/repair.py` `_move_sources`), and 0 for a job's own sightings. Re-sighting in
-- `app/ingest.py` leaves `folded` untouched. `app/queries.py` `apply_url` ranks non-folded
-- links ahead of folded links within the same source tier, so a folded copy's link never
-- outranks the kept job's own link however recently it is seen again.
--
-- No job data changes. To undo (stop the app first):
--   ALTER TABLE job_source DROP COLUMN folded;
--   DELETE FROM schema_migrations WHERE version = 60;

ALTER TABLE job_source ADD COLUMN folded INTEGER NOT NULL DEFAULT 0 CHECK (folded IN (0, 1));
