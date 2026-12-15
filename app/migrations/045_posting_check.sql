-- 045: the daily check of each open job's posting link (HIR-739).
--
-- Why. A job known only from a search source stays open 30 days after its last sighting,
-- because those sources stop re-finding a live posting at a fixed age. Job 912 (xHeron on
-- StepStone) stayed second in the Berlin list for days after StepStone took it down. Once a
-- day `python -m app posting-check` opens the link of every open job first seen more than
-- 7 days ago and records here what it found (app/posting_check.py).
--
-- One row per job, written over on every check:
--   url         the link that was opened (the one the job list's Apply button goes to);
--   checked_at  when (ISO 8601 UTC), so a job is opened at most once a day;
--   outcome     'live'    the page loaded and does not say the posting is over;
--               'gone'    the site answered "not found" or "gone" (404, 410);
--               'ended'   the page loaded and says the posting is over;
--               'refused' the site refused the visit (401, 403, 429);
--               'unclear' any other answer, an error or a timeout;
--   detail      the answer's status code, the wording that matched, or the error;
--   dead_at     when the link was last found dead ('gone' or 'ended'); NULL once it is
--               found live again. A refused or unclear visit leaves it as it was.
--
-- The open rule (app/queries.py `open_clause`) treats a job as closed while dead_at is at
-- or after the job's last sighting: a source listing it again after the check reopens it.
-- Nothing in `job` changes and no job is removed: emptying dead_at reopens every job.

CREATE TABLE posting_check (
    job_id     INTEGER PRIMARY KEY REFERENCES job (id) ON DELETE CASCADE,
    url        TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    outcome    TEXT NOT NULL CHECK (outcome IN ('live', 'gone', 'ended', 'refused', 'unclear')),
    detail     TEXT,
    dead_at    TEXT
);
