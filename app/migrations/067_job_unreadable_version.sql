-- 067: mark unreadable or re-read-failed jobs instead of deleting them (HIR-679).
--
-- Why. Two consecutive empty readings previously ran DELETE FROM job, including jobs that
-- already had a good reading under an older extractor version. Storing `unreadable_version`
-- leaves the job row (and any prior skills, places, and sources) in place, skips it for
-- that extractor version, hides never-read unreadable jobs from public reads, and gives
-- every marked job two fresh tries when the extractor version changes.
--
-- Rebuilds `job_filter` (061) to include `unreadable_version` so chart and count queries
-- stay on the covering index without fetching full job rows.
--
-- To undo: ignore `unreadable_version` and restore `job_filter` to its 061 definition.

ALTER TABLE job ADD COLUMN unreadable_version TEXT;

DROP INDEX IF EXISTS job_filter;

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
