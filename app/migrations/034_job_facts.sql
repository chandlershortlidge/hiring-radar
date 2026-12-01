-- 034: the facts the opened job shows above its skills (HIR-545).
--
-- One row per job: a two-sentence summary, three duties, and the plain facts a visitor
-- scans for: work mode, years of experience, salary and the degree's field. Written by a
-- small reading of its own (app/job_facts.py), separate from the skill reading, so asking
-- for these never changes the skill reader's instructions, its scores or its version.
--
-- Every value but the summary and duties is backed by a quote from the posting (*_signal),
-- found in the posting text, or it is NULL. NULL means "the posting does not say", which
-- the page shows as "Not specified".
--
-- facts_version: hash of this reading's prompt, tool schema and model. A job whose row
-- carries another version is read again; no row at all means never read.
-- years_min / years_max: whole years. "6+ years" is min 6, max NULL.
-- salary_min / salary_max: whole amounts in salary_currency per salary_period. For a
-- posting with one range per location, the range for the job's own city.
-- To undo: a migration that drops the table; only app/job_facts.py writes it and
-- app/queries.py's job_detail reads it.

CREATE TABLE job_facts (
    job_id            INTEGER PRIMARY KEY REFERENCES job(id) ON DELETE CASCADE,
    facts_version     TEXT NOT NULL,
    model             TEXT NOT NULL,
    read_at           TEXT NOT NULL,                     -- ISO 8601 UTC
    summary           TEXT,
    duties            TEXT NOT NULL DEFAULT '[]',        -- JSON list of up to 3 strings
    work_mode         TEXT CHECK (work_mode IN ('on_site', 'hybrid', 'remote')),
    work_mode_signal  TEXT,
    years_min         INTEGER,
    years_max         INTEGER,
    years_signal      TEXT,
    salary_min        INTEGER,
    salary_max        INTEGER,
    salary_currency   TEXT CHECK (salary_currency IN ('USD', 'EUR', 'GBP', 'CHF')),
    salary_period     TEXT CHECK (salary_period IN ('year', 'month', 'hour')),
    salary_signal     TEXT,
    education_field   TEXT,
    education_signal  TEXT,
    usage             TEXT                               -- JSON token counts of the reading
);
