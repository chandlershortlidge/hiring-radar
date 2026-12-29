-- 068: Data Engineer becomes a seventh live career track (HIR-399,
-- decisions/2026-12-28-hir-399-data-engineer-track.md).
--
-- Adds 'data-engineer' to job.family's CHECK constraint (HIR-311: database and app/scope.py
-- hold the same list). SQLite cannot alter a CHECK constraint in place and refuses DROP COLUMN
-- while any index references the column, so we copy job.family into family_068 with the wider
-- CHECK, drop both indexes that reference family (job_family and job_filter from migration
-- 067), drop the old column, rename family_068 to family, and recreate both indexes
-- identically.
--
-- Existing stored jobs whose titles belong to data-engineer are moved afterward via
-- scripts/refamily_jobs.py through repair.yml so Python's full stored_family() rule
-- (including employer/URL gig checks and precedence over ML Platform / AI roles) decides
-- every row without maintaining a second SQL copy.
--
-- To undo: set data-engineer to incubating in app/scope.py to hide it immediately, or move
-- any 'data-engineer' rows back with scripts/refamily_jobs.py after reverting app/scope.py
-- and app/ingest.py, then narrow the CHECK with a new migration.

ALTER TABLE job ADD COLUMN family_068 TEXT CHECK (
    family_068 IN ('ai-engineer', 'ml-engineer', 'data-scientist', 'ml-platform', 'research',
                   'forward-deployed-engineer', 'data-engineer', 'software-engineer',
                   'non-ai-other'));
UPDATE job SET family_068 = family;
DROP INDEX job_filter;
DROP INDEX job_family;
ALTER TABLE job DROP COLUMN family;
ALTER TABLE job RENAME COLUMN family_068 TO family;
CREATE INDEX job_family ON job (family);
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
