-- 068: add 'intern' to job.seniority CHECK constraint (HIR-241).
--
-- Internships (Praktikum, Pflichtpraktikum, intern, internship) and student jobs
-- (Werkstudent, working student, workingstudent) now store as 'intern' (always 'stated')
-- instead of folding into 'junior'. Graduate, entry-level, and trainee programmes stay
-- 'junior'.
--
-- SQLite cannot alter a CHECK constraint in place and refuses DROP COLUMN while any index
-- references the column, so we copy job.seniority into seniority_068 with the wider CHECK,
-- drop both indexes that reference seniority (job_seniority from 004 and job_filter from
-- 067), drop the old column, rename seniority_068 to seniority, and recreate both indexes
-- identically (matching migration 065's pattern).
--
-- Note: if open PR #1241 (068_data_engineer.sql) merges before this PR, renumber this
-- migration to 069_intern_seniority.sql and re-run scripts/record_migration_hashes.py.
--
-- To undo: reset any 'intern' rows back to 'junior' via scripts/reseniority_jobs.py after
-- reverting app/seniority.py and app/extract.py, then narrow the CHECK in a new migration.

ALTER TABLE job ADD COLUMN seniority_068 TEXT CHECK (
    seniority_068 IN ('intern', 'junior', 'mid', 'senior'));
UPDATE job SET seniority_068 = seniority;
DROP INDEX job_filter;
DROP INDEX job_seniority;
ALTER TABLE job DROP COLUMN seniority;
ALTER TABLE job RENAME COLUMN seniority_068 TO seniority;
CREATE INDEX job_seniority ON job (seniority);
CREATE INDEX job_filter ON job (
    family, duplicate_of, extracted_version, read_version, unreadable_version, seniority,
    german, degree, degree_or_equivalent, degree_requirement, production, last_seen,
    first_seen, company, title,
    length(description_text),
    instr(
        replace(
            replace(
                replace(
                    replace(
                        replace(lower(description_text), 'quota-carrying rep', ' '),
                        'quota-carrying seller', ' '
                    ),
                    'quota-carrying ae', ' '
                ),
                'quota-carrying account executive', ' '
            ),
            'quota-carrying team', ' '
        ),
        'quota-carrying'
    )
        + instr(
            replace(
                replace(
                    replace(
                        replace(
                            replace(lower(description_text), 'quota carrying rep', ' '),
                            'quota carrying seller', ' '
                        ),
                        'quota carrying ae', ' '
                    ),
                    'quota carrying account executive', ' '
                ),
                'quota carrying team', ' '
            ),
            'quota carrying'
        )
        + instr(lower(description_text), 'carry a quota')
        + instr(lower(description_text), 'carry a revenue quota')
);
