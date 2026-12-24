-- 063: per-city and per-named-zone salary bands for multi-city jobs (HIR-1288).
--
-- Why. `job_facts` holds one salary per job, so multi-city postings with distinct stated bands
-- per city or per named pay zone (e.g. Zone 1 for San Francisco / New York vs. Zone 2 for
-- Austin / Denver) stay blank (HIR-827, HIR-926). This table stores each explicitly mapped
-- (job_id, place) band plus any normalized zone label, soft-cleared via `active = 0` so no
-- code deletes from a `job_*` table.
--
-- Data-version triggers match migration 047 / 054 so the server's kept answers drop when a
-- job's pay bands change (tests/test_kept_answers.py).
--
-- No existing job data changes. To undo (stop the app first): drop the three
-- data_version_job_pay_band_* triggers and the job_pay_band table, then remove
-- version 63 from schema_migrations.

CREATE TABLE job_pay_band (
    job_id          INTEGER NOT NULL REFERENCES job(id) ON DELETE CASCADE,
    place           TEXT NOT NULL,
    zone_label      TEXT,
    salary_min      INTEGER,
    salary_max      INTEGER NOT NULL CHECK (salary_max > 0),
    salary_currency TEXT NOT NULL CHECK (salary_currency IN ('USD', 'EUR', 'GBP', 'CHF')),
    salary_period   TEXT NOT NULL CHECK (salary_period IN ('year', 'month', 'hour')),
    salary_signal   TEXT NOT NULL,
    active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    PRIMARY KEY (job_id, place)
);

CREATE INDEX idx_job_pay_band_active ON job_pay_band(job_id) WHERE active = 1;

CREATE TRIGGER data_version_job_pay_band_insert AFTER INSERT ON job_pay_band
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_pay_band_update AFTER UPDATE ON job_pay_band
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_pay_band_delete AFTER DELETE ON job_pay_band
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
