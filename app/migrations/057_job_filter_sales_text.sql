-- 057: rebuild the job_filter index (043) so the sales-quota expression leaves out
-- colleague references ("quota-carrying rep", "quota-carrying sellers", "quota-carrying
-- AEs", "quota-carrying account executives", "quota-carrying team") without reading any
-- posting's text (HIR-1243).
--
-- Why. Harvey's "Senior AI Enablement Engineer, GTM" (job 1069) is a builder whose text
-- mentions earning credibility with "a quota-carrying rep". Narrowing SALES_TEXT_PHRASES
-- with SALES_TEXT_EXCLUSIONS in app/ingest.py and app/queries.py changes the expression in
-- _SALES_TEXT_HITS; rebuilding job_filter with the exact same expression keeps the chart's
-- queries on the covering index ("USING COVERING INDEX") instead of reading posting rows.
--
-- Nothing stored changes: an index is rebuilt, no row is touched. To undo: a migration that
-- drops `job_filter` and creates it again as 043 wrote it.

DROP INDEX job_filter;

CREATE INDEX job_filter ON job (
    family, duplicate_of, extracted_version, seniority, german, degree, degree_or_equivalent,
    degree_requirement, production, last_seen, first_seen, company, title,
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
