## 2026-12-27 — Mark unreadable and re-read-failed jobs instead of deleting them (HIR-679)

Implements the full authorized fix approved by Chandler on 2026-12-07 (superseding the 2026-11-05 auto-delete rule in `HIR-172`):

- Added `job.unreadable_version` (migration `067_job_unreadable_version.sql`, included in `job_filter` covering index).
- Removed `DELETE FROM job` from the extraction path (`app/pipeline.py`). After `BLANK_READ_LIMIT` (2) consecutive empty reads, a job is marked `unreadable_version = version` with `blank_extractions = 0` instead of deleted (and is not inserted into `dropped_posting`, keeping `app/invariants.py::dropped_but_stored` clean; existing `job_source` rows prevent re-inserts on poll).
- Never-read jobs (`extracted_version IS NULL AND read_version IS NULL`) marked `unreadable_version` stay hidden from public dashboard reads (`public_clause()`) and leave the queue for that version.
- Previously read jobs keep their prior `extracted_version`, skills, places, and sources intact, leave the queue for the failing version, and are counted under `reread_failed`.
- When the extractor version changes, marked jobs re-enter the queue with two fresh tries (`blank_extractions` was reset on mark).
- Added `UNREADABLE_MARK_CAP = 20`: once a single run marks 20 jobs, it sets `stopped_marking = True` and leaves any further empty readings unmarked for that run.
