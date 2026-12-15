-- 041: one index that answers every job filter the chart and the counts apply, so those
-- requests never read a job's row (HIR-712).
--
-- Why. A job's row holds its whole posting text in the middle, and every column added
-- since (family, seniority, german, degree, production, duplicate_of) sits after it, so
-- SQLite reads through the posting text to reach any of them. The chart's job filter also
-- measures each posting's length (MIN_TEXT_CHARS in app/queries.py), which reads the text
-- in full. Every chart, count and header request scans every job that way, several times:
-- on a copy shaped like the live data one city page read ~540 MB from a 27 MB database,
-- and on the live server (under 1 GB of memory) the Skill demand chart came after 15 s
-- and the robot visitor rolled a deploy back.
--
-- This index holds every job column app/queries.py filters the job set on, and the
-- posting's length as an expression, so SQLite answers those filters from the index
-- alone ("USING COVERING INDEX" in the query plan) and never touches the posting text.
-- `length(description_text)` must stay written exactly as the query writes it, or SQLite
-- will not match the two. tests/test_queries.py checks the chart's, the counts' and the
-- header's queries read no job row.
--
-- Nothing stored changes. A later migration that drops or rebuilds one of these columns
-- must drop this index first (SQLite refuses to drop an indexed column) and create it
-- again after. To undo: a migration with `DROP INDEX job_filter;`.

CREATE INDEX job_filter ON job (
    family, duplicate_of, extracted_version, seniority, german, degree, degree_or_equivalent,
    degree_requirement, production, last_seen, first_seen, company, title,
    length(description_text)
);
