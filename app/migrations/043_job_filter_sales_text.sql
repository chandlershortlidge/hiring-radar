-- 043: the job filter index (041) also answers "does the posting's text say the role
-- carries a sales quota?", so the chart can leave such postings out without reading any
-- posting's text (HIR-319).
--
-- Why. The chart now leaves out a stored posting whose own text says it carries a sales
-- quota (SALES_TEXT_PHRASES in app/ingest.py, DECISIONS 2026-12-10). Asked of the table,
-- that question reads every posting's text on every chart request, which is what 041 was
-- written to stop (the live server's chart came after 15 s). Held in the index as one
-- expression, it is worked out once per posting, when the posting is stored, and the chart
-- reads only the index ("USING COVERING INDEX" in the query plan).
--
-- The expression must stay written exactly as app/queries.py builds it from
-- SALES_TEXT_PHRASES (the phrases, their order, `instr(lower(description_text), ...)` joined
-- with `+`), or SQLite will not match the two and goes back to reading every posting.
-- tests/test_queries.py checks the chart's queries read no job row, so changing the list
-- without a migration that rebuilds this index fails that test.
--
-- Nothing stored changes: an index is rebuilt, no row is touched. To undo: a migration that
-- drops `job_filter` and creates it again as 041 wrote it.

DROP INDEX job_filter;

CREATE INDEX job_filter ON job (
    family, duplicate_of, extracted_version, seniority, german, degree, degree_or_equivalent,
    degree_requirement, production, last_seen, first_seen, company, title,
    length(description_text),
    instr(lower(description_text), 'quota-carrying')
        + instr(lower(description_text), 'quota carrying')
        + instr(lower(description_text), 'carry a quota')
        + instr(lower(description_text), 'carry a revenue quota')
);
