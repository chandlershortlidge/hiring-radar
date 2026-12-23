-- 061: rebuild the job_filter index (057) to include read_version so chart queries can
-- keep jobs queued for a second reading (extracted_version IS NULL, read_version set)
-- without reading any posting's text (HIR-1082).
--
-- Why. A title/company repair or full-text swap clears extracted_version to queue a job
-- for re-reading while leaving read_version and its stored skills intact. Checking
-- read_version in _READ_NOT_LEGACY keeps those jobs in the charts; adding read_version to
-- job_filter keeps every chart and count query on the covering index ("USING COVERING
-- INDEX") instead of fetching full job rows.
--
-- Nothing stored changes: an index is rebuilt, no row is touched. To undo: a migration that
-- drops `job_filter` and creates it again as 057 wrote it.

DROP INDEX job_filter;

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
