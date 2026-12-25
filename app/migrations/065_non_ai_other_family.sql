-- 065: add dedicated hidden family 'non-ai-other' for non-AI postings ejected from the
-- AI tracks (HIR-1298, decisions/2026-12-25-hir-1298-separate-non-ai-other-family.md).
--
-- Previously NOT_AI_FAMILY reused 'software-engineer', which mixed ~234 non-AI roles
-- (Data Engineers, AI-trainer gigs, Support Engineers, DevOps/SRE, TPMs across 15 cities)
-- into the incubating Software Engineer track and caused /admin to overcount both stored
-- SWE postings and SWE Goldens.
--
-- SQLite cannot alter a CHECK constraint in place and refuses DROP COLUMN while any index
-- references the column, so we copy job.family into family_065 with the wider CHECK, drop
-- both indexes that reference family (job_family and job_filter from migration 061), drop
-- the old column, rename family_065 to family, and recreate both indexes identically.
-- Existing parked rows are moved afterward via scripts/refamily_jobs.py through repair.yml
-- so Python's full stored_family() rule (including employer/URL gig checks) decides every row.
--
-- To undo: move any 'non-ai-other' rows back with scripts/refamily_jobs.py after reverting
-- NOT_AI_FAMILY, then narrow the CHECK with a new migration.

ALTER TABLE job ADD COLUMN family_065 TEXT CHECK (
    family_065 IN ('ai-engineer', 'ml-engineer', 'data-scientist', 'ml-platform', 'research',
                   'forward-deployed-engineer', 'software-engineer', 'non-ai-other'));
UPDATE job SET family_065 = family;
DROP INDEX job_filter;
DROP INDEX job_family;
ALTER TABLE job DROP COLUMN family;
ALTER TABLE job RENAME COLUMN family_065 TO family;
CREATE INDEX job_family ON job (family);
CREATE INDEX job_filter ON job (
    family, duplicate_of, extracted_version, read_version, seniority, german, degree,
    degree_or_equivalent, degree_requirement, production, last_seen, first_seen, company,
    title,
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
