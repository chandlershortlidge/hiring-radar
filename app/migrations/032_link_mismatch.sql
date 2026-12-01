-- 032: a sighting's link that names a different job than the one stored (HIR-527).
--
-- Some feeds hand over a posting's text and a link to an unrelated posting: job 1577,
-- an AI engineer role, linked to a plastics process engineer job; job 2639, a software
-- and AI role, linked to a security-staff job in Bonn. Ingest now compares the words in
-- the link's address with the stored job's title when it writes the sighting
-- (`link_mismatch` in app/ingest.py) and records the verdict here:
--   1    the address names a job and shares no word with the title: review the link;
--   0    checked and fine, or the address carries too few words to judge;
--   NULL stored before this check. scripts/flag_link_mismatch.py judges those.
--
-- A mark only: nothing is hidden or deleted because of it.

ALTER TABLE job_source ADD COLUMN link_mismatch INTEGER CHECK (link_mismatch IN (0, 1));
